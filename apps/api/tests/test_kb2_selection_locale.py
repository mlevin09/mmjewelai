"""Canonical widget values retain their typed identity across UI locales."""

from types import SimpleNamespace

import pytest
from jewelai_parser import parse_full_message
from test_kb2_source_guards import parent
from test_kb2_source_guards import runtime as runtime

from jewelai_api.natural_turn import transition
from jewelai_api.semantic_kb2 import SemanticChangeV2, SemanticProposalV2, evaluate_input


def selected_input(runtime, locale, *, proposed="earrings", component="product"):
    before = parent()
    text = "That is my choice." if locale == "en" else "Это мой выбор."
    meaning = SemanticProposalV2(
        based_on_revision=before.revision_id,
        intent="creation",
        changes=(
            SemanticChangeV2(
                proposal_id="typed",
                target="jewelry_type",
                value=proposed,
                component=component,
                disposition="selection",
                selection_index=0,
            ),
        ),
    )
    outcomes = evaluate_input(
        meaning,
        text=text,
        parsed=parse_full_message(text, locale=locale, dictionary=runtime.lexicon),
        revision=before,
        runtime=runtime,
        locale=locale,
        selections=(SimpleNamespace(target="jewelry_type", value="earrings"),),
    )
    design, decisions = transition(before, before.event.source, outcomes, runtime)
    return outcomes, design, decisions


@pytest.mark.parametrize("locale", ["en", "ru"])
def test_canonical_widget_selection_uses_governed_locale_label(runtime, locale):
    outcomes, design, decisions = selected_input(runtime, locale)
    assert design.jewelry_type.value == "earrings"
    assert outcomes[0].source is None
    assert outcomes[0].qualification["outcome"] == "reviewed_user_normalization"
    assert outcomes[0].qualification["entity_id"] == "test.product.earrings"
    assert decisions[0].outcome == "SAVED"
    assert decisions[0].matrix["outcome"] == "APPLIED"
    assert design.metal.material is None and not design.stone_groups


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("invalid", ["value_disagreement", "wrong_component"])
def test_widget_selection_does_not_bypass_value_or_component(runtime, locale, invalid):
    outcomes, design, decisions = selected_input(
        runtime,
        locale,
        proposed="pendant" if invalid == "value_disagreement" else "earrings",
        component="stone" if invalid == "wrong_component" else "product",
    )
    assert design.jewelry_type is None
    assert not any(decision.outcome == "SAVED" for decision in decisions)
    assert outcomes[0].reason == (
        "source_unresolved" if invalid == "value_disagreement" else "component_unresolved"
    )
