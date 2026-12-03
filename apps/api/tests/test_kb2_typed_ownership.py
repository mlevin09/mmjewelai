"""Typed values retain source target/subject/group authority before canonical Matrix."""

import json

import pytest
from jewelai_domain.models_v1_1 import DesignV1_2
from jewelai_parser import parse_full_message
from kb2_story_fixtures import publish_story_fixture
from test_kb2_source_guards import parent
from test_kb2_source_guards import runtime as runtime
from test_natural_turn import Model, post, prepare
from test_st02_round import client_for

from jewelai_api.conversation_model import UntrustedConversationDraft
from jewelai_api.natural_turn import REPLY_VERSION, transition
from jewelai_api.semantic_kb2 import SemanticChangeV2, SemanticProposalV2, evaluate_input
from jewelai_api.settings import PromptEnrichmentRuntimeConfig

DIMENSIONS = {
    "length": {"value": 6.0, "unit": "mm"},
    "width": {"value": 4.0, "unit": "mm"},
    "depth": {"value": 3.0, "unit": "mm"},
}


def test_typed_source_target_subject_and_group_binding(runtime):
    cases = [
        (
            "center-dimensions-product",
            "I want a ring with a center stone measuring 6x4x3 mm.",
            "product.overall_dimensions",
            "product",
            DIMENSIONS,
            "6x4x3 mm",
            (),
            False,
        ),
        (
            "center-dimensions-head",
            "I want a ring with a center stone measuring 6x4x3 mm.",
            "construction.ring.head_dimensions",
            "product",
            DIMENSIONS,
            "6x4x3 mm",
            (),
            False,
        ),
        (
            "center-dimensions-positive",
            "I want a center stone measuring 6x4x3 mm.",
            "center_stone.dimensions",
            "center_stone",
            DIMENSIONS,
            "6x4x3 mm",
            (),
            True,
        ),
        (
            "product-binding-absent",
            "I want a ring measuring 6x4x3 mm overall.",
            "product.overall_dimensions",
            "product",
            DIMENSIONS,
            "6x4x3 mm",
            (),
            False,
        ),
        (
            "product-cannot-be-center",
            "I want a ring measuring 6x4x3 mm overall.",
            "center_stone.dimensions",
            "center_stone",
            DIMENSIONS,
            "6x4x3 mm",
            (),
            False,
        ),
        (
            "center-weight-positive",
            "I want a center stone weighing 0.8 ct.",
            "center_stone.weight",
            "center_stone",
            {"value": 0.8, "unit": "ct"},
            "0.8 ct",
            (),
            True,
        ),
        (
            "center-cannot-be-neutral",
            "I want a center stone weighing 1 ct oval sapphire.",
            "stone.weight",
            "stone",
            {"value": 1.0, "unit": "ct"},
            "1 ct",
            ("oval", "sapphire"),
            False,
        ),
        (
            "neutral-weight-positive",
            "I want a 1 ct oval sapphire.",
            "stone.weight",
            "stone",
            {"value": 1.0, "unit": "ct"},
            "1 ct",
            ("oval", "sapphire"),
            True,
        ),
        (
            "neutral-other-group",
            "I want 1 ct oval sapphire and 2 ct pear diamond.",
            "stone.weight",
            "stone",
            {"value": 1.0, "unit": "ct"},
            "1 ct",
            ("pear", "diamond"),
            False,
        ),
        (
            "neutral-wrong-attribute",
            "I want a 1 ct oval sapphire.",
            "stone.dimensions",
            "stone",
            {"value": 1.0, "unit": "ct"},
            "1 ct",
            ("oval", "sapphire"),
            False,
        ),
        (
            "purity-positive",
            "I want 18K gold.",
            "metal.purity",
            "product_body",
            {"value": 18.0, "unit": "karat"},
            "18K",
            (),
            True,
        ),
        (
            "purity-wrong-component",
            "I want a center stone of 18K gold.",
            "metal.purity",
            "product_body",
            {"value": 18.0, "unit": "karat"},
            "18K",
            (),
            False,
        ),
        (
            "quantity-no-binding",
            "I want two side diamonds.",
            "stone.count",
            "stone",
            {"value": 2, "scope": "per_item"},
            "two",
            ("diamonds",),
            False,
        ),
        (
            "style-positive",
            "I want minimalist style.",
            "style",
            "product",
            ["minimalist"],
            "minimalist",
            (),
            True,
        ),
        (
            "style-other-collection",
            "I want minimalist style.",
            "style_descriptors",
            "product",
            ["minimalist"],
            "minimalist",
            (),
            False,
        ),
    ]
    for name, text, target, component, value, quote, group, saved in cases:
        before = parent()
        parsed = parse_full_message(text, locale="en", dictionary=runtime.lexicon)
        meaning = SemanticProposalV2(
            based_on_revision=before.revision_id,
            intent="creation",
            changes=(
                SemanticChangeV2(
                    proposal_id=name,
                    target=target,
                    value=value,
                    component=component,
                    disposition="selection",
                    source_phrase=quote,
                    group_sources=group,
                ),
            ),
        )
        candidates = evaluate_input(
            meaning, text=text, parsed=parsed, revision=before, runtime=runtime, locale="en"
        )
        design, outcomes = transition(before, before.event.source, candidates, runtime)
        outcome = next(o for o in outcomes if o.proposal_id == name)
        assert (outcome.outcome == "SAVED") is saved, (name, outcome)
        if not saved:
            assert design == DesignV1_2.model_validate(before.design.model_dump(mode="json")), name
            assert outcome.matrix is None, name
        print(
            "TYPED_BINDING_CASE",
            json.dumps(
                dict(case=name, input=text, outcome=outcome.model_dump(mode="json")),
                ensure_ascii=False,
            ),
        )


@pytest.mark.parametrize("locale", ["en", "ru"])
@pytest.mark.parametrize("case", ["center_to_product", "center_to_center", "product_to_product"])
def test_typed_dimensions_http_fresh_reload_preserves_unrelated_fact(engine, locale, case):
    target = (
        "center_stone.dimensions" if case == "center_to_center" else "product.overall_dimensions"
    )
    component = "center_stone" if case == "center_to_center" else "product"
    raw = (
        "I want gold. I want a ring with a center stone measuring 6x4x3 mm."
        if locale == "en"
        else "Хочу золото. Хочу кольцо с центральным камнем размером 6x4x3 мм."
    )
    if case == "product_to_product":
        raw = (
            "I want gold. I want a ring measuring 6x4x3 mm overall."
            if locale == "en"
            else "Хочу золото. Хочу кольцо размером 6x4x3 мм."
        )
    quote = "6x4x3 mm" if locale == "en" else "6x4x3 мм"

    class TypedModel(Model):
        def interpret(self, context):
            return SemanticProposalV2(
                based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
                intent="creation",
                changes=(
                    SemanticChangeV2(
                        proposal_id="metal",
                        target="metal.material",
                        value="gold",
                        component="product_body",
                        disposition="selection",
                        source_phrase="gold" if locale == "en" else "золото",
                    ),
                    SemanticChangeV2(
                        proposal_id="dimensions",
                        target=target,
                        value=DIMENSIONS,
                        component=component,
                        disposition="selection",
                        source_phrase=quote,
                    ),
                ),
            )

        def draft_reply(self, context):
            return UntrustedConversationDraft(
                text="The accepted details were saved."
                if locale == "en"
                else "Сохранены принятые детали.",
                provider=self.config.provider,
                model=self.config.model,
                prompt_version=REPLY_VERSION,
            )

    publish_story_fixture(engine)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), TypedModel()) as (client, app):
        sid, oid, before, request = prepare(client, app, locale, raw)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.text
        body = response.json()
        design = body["current_revision"]["design"]
        assert design["metal"]["material"]["value"] == "gold"
        assert design["product"]["overall_dimensions"] is None
        if case == "center_to_center":
            assert design["center_stone"]["dimensions"]["value"] == DIMENSIONS
        else:
            assert design["center_stone"]["dimensions"] is None
            outcome = next(
                o
                for o in body["evidence"]["candidate_outcomes"]
                if o["proposal_id"] == "dimensions"
            )
            assert outcome["reason"] == "typed_source_binding_mismatch"
            assert outcome["matrix"] is None
            assert any(
                o["reason"] == "missing_model_proposal"
                and o["proposed_target"] == "center_stone.dimensions"
                for o in body["evidence"]["candidate_outcomes"]
            )
        assert (
            app.state.prompt_enrichment_service.repository.get_revision(
                sid, before.revision_id, oid
            )
            == before
        )
        assert post(client, sid, oid, request).json() == body
        print(
            "TYPED_OWNERSHIP_HTTP",
            json.dumps(
                dict(
                    case=case,
                    locale=locale,
                    input=request,
                    before=before.model_dump(mode="json"),
                    response=body,
                ),
                ensure_ascii=False,
            ),
        )
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, _):
        reread = client.get(
            f"/v1/sessions/{sid}/prompt-enrichment/first-turn?turn_version=2.0.0",
            headers={"X-Organization-ID": str(oid)},
        )
        assert reread.status_code == 200 and reread.json() == body, reread.text
