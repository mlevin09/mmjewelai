"""Independent source/Parser/SO controls, including a missing Parser candidate."""

from copy import deepcopy
from dataclasses import replace

import pytest
from jewelai_parser import parse_full_message
from test_conversation_model import context_inputs as context_inputs
from test_natural_turn import Model
from test_professional_knowledge_http import real_config as real_config

from jewelai_api.conversation_model import build_conversation_context
from jewelai_api.semantic_proposal import SemanticProposal, arbitrate


def inputs(context_inputs, text, locale="en"):
    # A fresh canonical State, with immutable fixture revision/authority retained.
    old = context_inputs["committed_revision"]
    data = old.design.model_dump(mode="json")
    data["jewelry_type"] = None
    data["metal"]["material"] = None
    data["metal"]["color"] = None
    revision = old.model_copy(update={"design": type(old.design).model_validate(data)})
    args = {**context_inputs, "committed_revision": revision}
    context = build_conversation_context(**args, original_text=text, locale=locale)
    context = replace(context, semantic_evidence_json='{"typed_selections":[]}')
    proposal = Model().interpret(context)
    parsed = parse_full_message(
        text,
        locale=locale,
        dictionary=args["dictionary"],
        knowledge_runtime=args["active_runtime"].compiled_runtime,
    )
    return proposal, dict(
        text=text,
        parsed=parsed,
        revision=revision,
        dictionary=args["dictionary"],
        runtime=args["active_runtime"].compiled_runtime,
        locale=locale,
    )


@pytest.mark.parametrize(
    "locale,text",
    [
        ("en", "I want white gold earrings with two sapphires."),
        ("ru", "Хочу серьги из белого золота с двумя сапфирами."),
    ],
)
def test_explicit_product_accepts_but_stone_allocation_is_not_invented(
    context_inputs, locale, text
):
    proposal, args = inputs(context_inputs, text, locale)
    before = args["revision"].model_dump_json()
    decisions = arbitrate(proposal, **args)
    outcomes = {c.target: d.outcome for c, d in zip(proposal.changes, decisions, strict=True)}
    assert outcomes == {
        "jewelry_type": "ACCEPT",
        "metal.material": "ACCEPT",
        "metal.color": "ACCEPT",
        "stone.material": "CLARIFY",
        "stone.count": "CLARIFY",
    }
    assert args["revision"].model_dump_json() == before


def test_missing_parser_candidate_is_not_an_automatic_veto(context_inputs):
    proposal, args = inputs(context_inputs, "I want white gold earrings.")
    parsed = args["parsed"]
    args["parsed"] = parsed.model_copy(
        update={"candidates": tuple(c for c in parsed.candidates if c.target != "jewelry_type")}
    )
    decisions = arbitrate(proposal, **args)
    d = next(
        d for c, d in zip(proposal.changes, decisions, strict=True) if c.target == "jewelry_type"
    )
    assert d.outcome == "ACCEPT" and d.mapping_ids and not d.parser_candidate_ids


def test_compact_quotes_are_anchored_by_so_and_original_proposal_is_unchanged(context_inputs):
    proposal, args = inputs(context_inputs, "I want white gold earrings with two sapphires.")
    raw = proposal.model_dump(mode="json")
    for c in raw["changes"]:
        c["source_phrase"] = c["source"]["text"]
        c["source"] = None
    quoted = SemanticProposal.model_validate(raw)
    before = quoted.model_dump_json()
    decisions = arbitrate(quoted, **args)
    assert [d.outcome for d in decisions] == ["ACCEPT", "ACCEPT", "ACCEPT", "CLARIFY", "CLARIFY"]
    for decision in decisions:
        span = decision.source_span
        assert span is not None and args["text"][span.start : span.end] == span.text
    assert quoted.model_dump_json() == before


@pytest.mark.parametrize("phrase", ["platinum", "gold"])
def test_missing_or_repeated_quote_cannot_select_arbitrary_occurrence(context_inputs, phrase):
    proposal, args = inputs(
        context_inputs, "I want white gold earrings and I do not want gold earrings."
    )
    c = proposal.changes[1].model_copy(update={"source": None, "source_phrase": phrase})
    proposal = proposal.model_copy(update={"changes": (c,)})
    result = arbitrate(proposal, **args)[0]
    assert result.outcome == "CLARIFY" and result.reason == "source_mismatch"
    assert result.source_span is None


@pytest.mark.parametrize(
    "text",
    [
        "I want information about white gold earrings.",
        "I want to discuss white gold earrings.",
        "Хочу серьги из белого золота обсудить.",
        "I do not want white gold earrings.",
        "I want earrings with gold center stones.",
    ],
)
def test_interpreter_agreement_never_overrides_source_intent_or_owner(context_inputs, text):
    proposal, args = inputs(context_inputs, text, "ru" if "Х" in text else "en")
    decisions = arbitrate(proposal, **args)
    if "gold center stones" in text:
        assert (
            next(
                d
                for c, d in zip(proposal.changes, decisions, strict=True)
                if c.target == "metal.material"
            ).outcome
            != "ACCEPT"
        )
    else:
        assert not any(d.outcome == "ACCEPT" for d in decisions)


@pytest.mark.parametrize(
    "kind",
    ["bad_span", "wrong_owner", "wrong_value", "wrong_revision", "question", "recommendation"],
)
def test_malformed_or_nonselection_proposals_never_write(context_inputs, kind):
    proposal, args = inputs(context_inputs, "I want white gold earrings.")
    payload = deepcopy(proposal.model_dump(mode="json"))
    c = payload["changes"][0]
    if kind == "bad_span":
        c["source"]["text"] = "ring"
    elif kind == "wrong_owner":
        c["component"] = "center_stone"
    elif kind == "wrong_value":
        c["value"] = "ring"
    elif kind == "wrong_revision":
        payload["based_on_revision"] = "00000000-0000-0000-0000-000000000000"
    else:
        c["disposition"] = kind
    changed = SemanticProposal.model_validate(payload)
    assert arbitrate(changed, **args)[0].outcome != "ACCEPT"


def test_same_metal_at_different_sources_cannot_borrow_product_ownership(context_inputs):
    text = "I want gold earrings with gold center stones."
    proposal, args = inputs(context_inputs, text)
    material = next(c for c in proposal.changes if c.target == "metal.material")
    alien = material.model_copy(
        update={
            "proposal_id": "alien_gold",
            "source": material.source.model_copy(
                update={
                    "start": text.rindex("gold"),
                    "end": text.rindex("gold") + 4,
                }
            ),
        }
    )
    proposal = proposal.model_copy(update={"changes": (*proposal.changes, alien)})
    decisions = {d.proposal_id: d for d in arbitrate(proposal, **args)}
    assert decisions[material.proposal_id].outcome == "ACCEPT"
    assert decisions[alien.proposal_id].outcome != "ACCEPT"


@pytest.mark.parametrize(
    "locale,text",
    [
        ("en", "White gold earrings with two sapphires."),
        ("ru", "Серьги из белого золота с двумя сапфирами."),
    ],
)
def test_st01_nominal_design_idea_requires_no_desire_verb(context_inputs, locale, text):
    proposal, args = inputs(context_inputs, text, locale)
    assert [d.outcome for d in arbitrate(proposal, **args)] == [
        "ACCEPT",
        "ACCEPT",
        "ACCEPT",
        "CLARIFY",
        "CLARIFY",
    ]
    # Exact old decisions remain available to verify already-retained history.
    assert all(
        d.outcome != "ACCEPT" for d in arbitrate(proposal, **args, _legacy_source_proof=True)
    )


@pytest.mark.parametrize(
    "text",
    [
        "Information about white gold earrings.",
        "White gold earrings?",
        "Maybe white gold earrings.",
        "White gold earrings or a ring.",
        "Не серьги из белого золота.",
        "Серьги из белого золота обсудить.",
    ],
)
def test_st01_nominal_verifier_does_not_promote_questions_or_information(context_inputs, text):
    proposal, args = inputs(context_inputs, text, "ru" if "серьги" in text.lower() else "en")
    assert all(d.outcome != "ACCEPT" for d in arbitrate(proposal, **args))


def test_st01_matching_widget_and_raw_product_proposals_share_source_ownership(context_inputs):
    from jewelai_api.natural_turn import ProductSelection

    proposal, args = inputs(context_inputs, "I want white gold earrings with two sapphires.")
    typed = proposal.changes[0].model_copy(
        update={"proposal_id": "typed", "source": None, "selection_index": 0}
    )
    proposal = proposal.model_copy(update={"changes": (*proposal.changes, typed)})
    args["selections"] = (ProductSelection(value="earrings"),)
    decisions = arbitrate(proposal, **args)
    assert [d.outcome for d in decisions] == [
        "ACCEPT",
        "ACCEPT",
        "ACCEPT",
        "CLARIFY",
        "CLARIFY",
        "ACCEPT",
    ]
    assert decisions[0].source_span is not None and decisions[-1].source_span is None


def test_st01_widget_cannot_erase_unqualified_text_to_authorize_material(context_inputs):
    from jewelai_api.natural_turn import ProductSelection
    from jewelai_api.semantic_proposal import SourceSpan

    text = "Tell me about white gold"
    proposal, args = inputs(context_inputs, text)
    template = proposal.changes[0]
    typed = template.model_copy(
        update={
            "proposal_id": "typed",
            "target": "jewelry_type",
            "value": "earrings",
            "component": "product",
            "source": None,
            "selection_index": 0,
        }
    )
    fake_modifier = template.model_copy(
        update={
            "proposal_id": "erasure",
            "target": "metal.material",
            "value": "gold",
            "source": SourceSpan(start=0, end=13, text="Tell me about"),
        }
    )
    # A malicious model may call the information predicate a metal span. It
    # cannot erase that predicate to turn the actual gold mention into consent.
    proposal = proposal.model_copy(update={"changes": (typed, *proposal.changes, fake_modifier)})
    decisions = arbitrate(proposal, **args, selections=(ProductSelection(value="earrings"),))
    assert decisions[0].outcome == "ACCEPT"  # Only the actual separate widget.
    assert all(d.outcome != "ACCEPT" for d in decisions[1:])


def test_st01_source_span_cannot_overrun_original_text(context_inputs):
    from jewelai_api.natural_turn import ProductSelection

    proposal, args = inputs(context_inputs, "gold")
    material = proposal.changes[0]
    typed = material.model_copy(
        update={
            "proposal_id": "typed",
            "target": "jewelry_type",
            "value": "earrings",
            "component": "product",
            "source": None,
            "selection_index": 0,
        }
    )
    material = material.model_copy(
        update={
            "source": material.source.model_copy(update={"end": 1000}),
        }
    )
    proposal = proposal.model_copy(update={"changes": (typed, material)})
    decisions = arbitrate(proposal, **args, selections=(ProductSelection(value="earrings"),))
    assert decisions[0].outcome == "ACCEPT"
    assert decisions[1].outcome == "NO_COMMIT" and decisions[1].reason == "source_mismatch"
    assert decisions[1].source_span is None


@pytest.mark.parametrize(
    "text,product,metal,color",
    [
        ("Please make a platinum pendant.", "pendant", "platinum", None),
        ("I would like a yellow gold ring.", "ring", "gold", "yellow"),
    ],
)
def test_st01_source_proof_uses_artifacts_beyond_the_earrings_example(
    context_inputs, text, product, metal, color
):
    from jewelai_api.semantic_proposal import SemanticChange, SourceSpan

    proposal, args = inputs(context_inputs, text)
    values = [("jewelry_type", product, "product"), ("metal.material", metal, "product_body")]
    if color:
        values.append(("metal.color", color, "product_body"))
    changes = tuple(
        SemanticChange(
            proposal_id=f"model_{i}",
            target=target,
            value=value,
            component=component,
            disposition="selection",
            source=SourceSpan(
                start=text.index(value), end=text.index(value) + len(value), text=value
            ),
        )
        for i, (target, value, component) in enumerate(values)
    )
    proposal = proposal.model_copy(update={"changes": changes})
    decisions = arbitrate(proposal, **args)
    assert all(d.outcome == "ACCEPT" and d.mapping_ids for d in decisions)


@pytest.mark.parametrize(
    "locale,text,conflict",
    [
        ("en", "White gold earrings. No gold.", True),
        ("ru", "Серьги из белого золота. Не золото.", True),
        ("en", "White gold earrings. No white gold.", True),
        ("ru", "Серьги из белого золота. Не белое золото.", True),
        ("en", "White gold earrings. No yellow gold.", False),
        ("ru", "Серьги из белого золота. Не жёлтое золото.", False),
        ("en", "White gold earrings. No platinum.", False),
        ("ru", "Серьги из белого золота. Не платина.", False),
        ("en", "White gold earrings. No gold center stones.", False),
        ("ru", "Серьги из белого золота. Не золотые центральные камни.", False),
        ("en", "White gold earrings. No gold prongs.", False),
        ("en", "White gold earrings. No white platinum.", False),
        ("en", "White gold earrings. No white and yellow gold.", True),
        ("ru", "Серьги из белого золота. Не белое и жёлтое золото.", True),
        ("en", "White gold earrings. No yellow gold and no gold.", True),
        ("en", "White gold earrings. No gold for the center stone.", False),
        ("en", "White gold earrings. No ring.", False),
        ("ru", "Серьги из белого золота. Не кольцо.", False),
        ("en", "White gold earrings. Platinum prongs.", False),
        ("ru", "Серьги из белого золота. Платиновые крапаны.", False),
    ],
)
def test_cross_span_prohibition_respects_value_qualifiers_and_owner(
    context_inputs, locale, text, conflict
):
    proposal, args = inputs(context_inputs, text, locale)
    before = args["parsed"].model_dump_json()
    decisions = arbitrate(proposal, **args)
    by_target = {c.target: d for c, d in zip(proposal.changes, decisions, strict=True)}
    assert by_target["jewelry_type"].outcome == "ACCEPT"
    assert by_target["metal.material"].outcome == ("CLARIFY" if conflict else "ACCEPT")
    if conflict:
        assert by_target["metal.material"].reason == "interpreter_disagreement"
        ids = by_target["metal.material"].parser_candidate_ids
        assert any(
            c.classification == "prohibition" and c.candidate_id in ids
            for c in args["parsed"].candidates
        )
    else:
        assert by_target["metal.color"].outcome == "ACCEPT"
    assert args["parsed"].model_dump_json() == before


@pytest.mark.parametrize(
    "locale,text,target",
    [
        ("en", "White gold earrings; or a ring.", "jewelry_type"),
        ("ru", "Серьги из белого золота; или кольцо.", "jewelry_type"),
        ("en", "White gold earrings. Or platinum.", "metal.material"),
        ("ru", "Серьги из белого золота. Или платина.", "metal.material"),
    ],
)
def test_cross_span_alternative_cannot_be_omitted_by_model(context_inputs, locale, text, target):
    proposal, args = inputs(context_inputs, text, locale)
    before = args["parsed"].model_dump_json()
    decisions = arbitrate(proposal, **args)
    decision = next(
        d for c, d in zip(proposal.changes, decisions, strict=True) if c.target == target
    )
    assert decision.outcome == "CLARIFY"
    assert decision.reason == "competing_values"
    assert any(
        c.target == target
        and c.candidate_id in decision.parser_candidate_ids
        and c.evidence.text.casefold() in {"ring", "кольцо", "platinum", "платина"}
        for c in args["parsed"].candidates
    )
    assert args["parsed"].model_dump_json() == before


@pytest.mark.parametrize(
    "locale,text",
    [
        ("ru", "Хочу серьги из белого золота с двумя сапфирами"),
        ("en", "I want white gold earrings with two sapphires"),
    ],
)
def test_stone_source_contradiction_is_not_reported_as_allocation(context_inputs, locale, text):
    proposal, args = inputs(context_inputs, text, locale)
    proposal = proposal.model_copy(
        update={
            "changes": tuple(
                c.model_copy(update={"value": "emerald"}) if c.target == "stone.material" else c
                for c in proposal.changes
            )
        }
    )
    decisions = arbitrate(proposal, **args)
    stone = next(
        d for c, d in zip(proposal.changes, decisions, strict=True) if c.target == "stone.material"
    )
    assert stone.outcome == "CLARIFY"
    assert stone.reason == "interpreter_disagreement"
    assert stone.parser_candidate_ids
