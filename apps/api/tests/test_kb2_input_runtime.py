"""Published SQLite KB2 fixtures are local evidence, not PostgreSQL/provider acceptance."""

from conftest import ROOT
from first_turn_kb_fixtures import PIN, publish_source_fixture
from jewelai_domain.dictionary import load_domain_dictionary
from jewelai_persistence.knowledge_kb import KnowledgeApi

from jewelai_api.first_turn_knowledge import FirstTurnKnowledge
from jewelai_api.kb2_runtime import Kb2Runtime


def test_published_kb2_binding_uses_reviewed_terms_without_legacy_bundle(engine):
    factory = publish_source_fixture(engine)
    api = KnowledgeApi(factory, "semantic_orchestrator")
    runtime = Kb2Runtime.load(
        FirstTurnKnowledge(api, PIN), load_domain_dictionary(ROOT / "data/dictionary/v1.0.0.json")
    )
    assert runtime.binding.release_id == PIN
    assert runtime.binding.manifest_checksum == api.get_release(PIN)["checksum"]
    assert runtime.binding.policy_revision_ids
    assert runtime.lexicon.normalize("sapphire", locale="en").outcome == "resolved"
    result = runtime.qualify("sapphire", locale="en")
    assert result["outcome"] == "reviewed_user_normalization"
    assert result["entity_id"] == "gem.corundum.sapphire"
    assert (
        Kb2Runtime.load(
            FirstTurnKnowledge(api, PIN),
            load_domain_dictionary(ROOT / "data/dictionary/v1.0.0.json"),
        ).binding
        == runtime.binding
    )
    print("KB2_INPUT_RUNTIME_EVIDENCE", runtime.binding.model_dump_json(), result)


def test_kb2_boot_options_and_legacy_route_without_package(engine, monkeypatch):
    from test_natural_turn import prepare
    from test_st02_round import client_for

    from jewelai_api.prompt_enrichment_runtime import PromptEnrichmentRuntimeService
    from jewelai_api.settings import PromptEnrichmentRuntimeConfig

    publish_source_fixture(engine)

    def forbid_legacy(*args, **kwargs):
        raise AssertionError("Knowledge 1.x loader was reached")

    monkeypatch.setattr(PromptEnrichmentRuntimeService, "_load_release", forbid_legacy)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, app):
        sid, oid, _, _ = prepare(client, app, "en", "I want a pendant.", selected="pendant")
        response = client.get(
            f"/v1/sessions/{sid}/prompt-enrichment/first-turn/options",
            headers={"X-Organization-ID": str(oid)},
        )
        assert response.status_code == 200, response.json()
        assert response.json()["knowledge_binding"]["release_id"] == PIN
        # The fixture has no reviewed pendant term: options must not be invented.
        assert response.json()["options"] == []
        before = app.state.prompt_enrichment_service.repository.get_current_revision(sid, oid)
        legacy = client.get(
            f"/v1/sessions/{sid}/prompt-enrichment/first-turn",
            headers={"X-Organization-ID": str(oid)},
        )
        assert legacy.status_code == 410 and not legacy.json()["detail"]["state_changed"]
        assert (
            app.state.prompt_enrichment_service.repository.get_current_revision(sid, oid) == before
        )


def test_real_http_kb2_typed_first_turn_and_reload(engine, monkeypatch):
    import json

    from test_natural_turn import Model, post, prepare
    from test_st02_round import client_for

    from jewelai_api.conversation_model import UntrustedConversationDraft
    from jewelai_api.natural_turn import REPLY_VERSION
    from jewelai_api.prompt_enrichment_runtime import PromptEnrichmentRuntimeService
    from jewelai_api.semantic_kb2 import SemanticChangeV2, SemanticProposalV2
    from jewelai_api.settings import PromptEnrichmentRuntimeConfig

    class TypedModel(Model):
        def interpret(self, context):
            data = json.loads(context.committed_revision_json)
            self.calls.append(("meaning", context))
            return SemanticProposalV2(
                based_on_revision=data["revision_id"],
                intent="creation",
                changes=(
                    SemanticChangeV2(
                        proposal_id="gold",
                        target="metal.material",
                        value="gold",
                        component="product_body",
                        disposition="selection",
                        source_phrase="gold",
                    ),
                    SemanticChangeV2(
                        proposal_id="white",
                        target="metal.color",
                        value="white",
                        component="product_body",
                        disposition="selection",
                        source_phrase="white",
                    ),
                    SemanticChangeV2(
                        proposal_id="purity",
                        target="metal.purity",
                        value={"value": 18.0, "unit": "karat"},
                        component="product_body",
                        disposition="selection",
                        source_phrase="18K",
                    ),
                ),
            )

        def draft_reply(self, context):
            self.calls.append(("reply", context))
            return UntrustedConversationDraft(
                text="Saved 18K white gold.",
                provider="qwen",
                model=self.config.model,
                prompt_version=REPLY_VERSION,
            )

    def forbidden(*args, **kwargs):
        raise AssertionError("Legacy loader reached")

    monkeypatch.setattr(PromptEnrichmentRuntimeService, "_load_release", forbidden)
    publish_source_fixture(engine)
    model = TypedModel()
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        sid, oid, parent, request = prepare(client, app, "en", "I want 18K white gold.")
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["evidence"]["contract_version"] == "jewelai.us01.first-turn/3.0.0"
        assert body["evidence"]["matrix_version"] == "2.0.0"
        assert all(
            not outcome["matrix"]["applicable_policy_ids"]
            for outcome in body["evidence"]["candidate_outcomes"]
            if outcome["matrix"] is not None
        )
        print("KB2_TYPED_DIAGNOSTIC", json.dumps(body, ensure_ascii=False))
        revision = body["current_revision"]
        assert revision["schema_version"] == "1.2.0"
        assert revision["design"]["metal"]["purity"]["value"] == {"unit": "karat", "value": 18.0}
        assert revision["design"]["metal"]["material"]["value"] == "gold"
        assert revision["design"]["metal"]["color"]["value"] == "white"
        assert revision["design"]["stone_groups"] == []
        assert body["delivered_reply"]["origin"] == "model"
        assert len(model.calls) == 2
        assert (
            app.state.prompt_enrichment_service.repository.get_revision(
                sid, parent.revision_id, oid
            )
            == parent
        )
        retained = body
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, app):
        # Historical new-contract reads bind their retained published release,
        # independent of a changed current pin. No fallback/reinterpretation.
        current = app.state.prompt_enrichment_service.first_turn_knowledge
        app.state.prompt_enrichment_service.first_turn_knowledge = FirstTurnKnowledge(
            current.api, "not-the-retained-release"
        )
        response = client.get(
            f"/v1/sessions/{sid}/prompt-enrichment/first-turn?turn_version=2.0.0",
            headers={"X-Organization-ID": str(oid)},
        )
        assert response.status_code == 200, response.text
        assert response.json() == retained
        print(
            "KB2_TYPED_HTTP_EVIDENCE",
            json.dumps(
                dict(request=request, before=parent.model_dump(mode="json"), after=retained),
                ensure_ascii=False,
            ),
        )


def test_original_mixed_stones_real_http_keeps_three_neutral_groups(engine):
    import json

    from kb2_story_fixtures import publish_story_fixture
    from test_natural_turn import Model, post, prepare
    from test_st02_round import client_for

    from jewelai_api.conversation_model import UntrustedConversationDraft
    from jewelai_api.natural_turn import REPLY_VERSION
    from jewelai_api.semantic_kb2 import SemanticChangeV2, SemanticProposalV2
    from jewelai_api.settings import PromptEnrichmentRuntimeConfig

    raw = (
        "Design an elegant pair of 18K white gold earrings featuring oval-cut, deep "
        "cornflower-blue sapphires "
        "complemented by round brilliant-cut and pear-shaped diamonds. A contemporary"
        " interpretation of classic fine jewelry, "
        "with balanced proportions, refined composition, delicate prong settings and "
        "minimal visible metal. "
        "Ensure a structurally sound, manufacturable design. Photorealistic jewelry "
        "rendering, realistic gemstone optics, "
        "three-quarter view, clean white background."
    )

    import re

    browser_source = (ROOT / "apps/web/e2e/us01-browser.cjs").read_text()
    original = re.search(r'const PROFESSIONAL_REQUEST =\s*(".*?");', browser_source).group(1)
    assert raw == json.loads(original)

    class MixedModel(Model):
        def interpret(self, context):
            changes = []

            def add(target, value, quote, component="stone", group=()):
                changes.append(
                    SemanticChangeV2(
                        proposal_id=f"p{len(changes)}",
                        target=target,
                        value=value,
                        source_phrase=quote,
                        component=component,
                        disposition="selection",
                        group_sources=group,
                    )
                )

            add("jewelry_type", "earrings", "earrings", "product")
            add("metal.material", "gold", "gold", "product_body")
            add("metal.color", "white", "white gold", "product_body")
            add("metal.purity", {"value": 18.0, "unit": "karat"}, "18K", "product_body")
            for material, quote, shape, shape_quote in (
                ("sapphire", "sapphires", "oval", "oval-cut"),
                ("diamond", "diamonds", "round", "round brilliant-cut"),
                ("diamond", "diamonds", "pear", "pear-shaped"),
            ):
                group = (quote, shape_quote)
                add("stone.material", material, quote, group=group)
                add("stone.shape", shape, shape_quote, group=group)
            add(
                "stone.cut",
                "brilliant_cut",
                "brilliant-cut",
                group=("diamonds", "round brilliant-cut"),
            )
            add(
                "stone.color",
                "deep cornflower-blue",
                "deep cornflower-blue",
                group=("sapphires", "oval-cut"),
            )
            add("stone.setting", "prong_setting", "prong settings")
            add("style", "contemporary", "contemporary", "product")
            add("composition", "balanced", "balanced proportions", "product")
            add("construction.earring.pair_scope", "pair", "pair", "product")
            for quote in (
                "elegant",
                "classic fine jewelry",
                "refined composition",
                "minimal visible metal",
            ):
                add("style_descriptors", quote, quote, "product")
            # Untrusted model proposals preserve raw requirements even where no existing
            # typed/governed value binding can admit them. They cannot invent policy.
            for quote in (
                "structurally sound",
                "manufacturable design",
                "Photorealistic jewelry rendering",
                "realistic gemstone optics",
                "three-quarter view",
                "clean white background",
            ):
                add("visual_constraints", quote, quote, "product")
            return SemanticProposalV2(
                based_on_revision=json.loads(context.committed_revision_json)["revision_id"],
                intent="creation",
                changes=tuple(changes),
            )

        def draft_reply(self, context):
            return UntrustedConversationDraft(
                text=(
                    "Saved 18K white gold earrings with oval sapphires, round brilliant-cut "
                    "diamonds and pear-shaped diamonds. Other mentioned details remain "
                    "unresolved."
                ),
                provider="qwen",
                model=self.config.model,
                prompt_version=REPLY_VERSION,
            )

    publish_story_fixture(engine)
    with client_for(engine, PromptEnrichmentRuntimeConfig(), MixedModel()) as (client, app):
        sid, oid, parent, request = prepare(client, app, "en", raw)
        response = post(client, sid, oid, request)
        assert response.status_code == 201, response.text
        body = response.json()
        print(
            "KB2_MIXED_STONES_EVIDENCE",
            json.dumps(
                dict(request=request, before=parent.model_dump(mode="json"), after=body),
                ensure_ascii=False,
            ),
        )
        groups = body["current_revision"]["design"]["stone_groups"]
        actual = {
            (g["stones"]["material"]["value"], g["stones"]["shape"]["value"]): g for g in groups
        }
        assert set(actual) == {("sapphire", "oval"), ("diamond", "round"), ("diamond", "pear")}
        assert actual[("diamond", "round")]["stones"]["cut"]["value"] == "brilliant_cut"
        assert actual[("diamond", "pear")]["stones"]["cut"] is None
        assert all(g["quantity"] is None for g in groups)
        assert all(g["stones"]["color"] is None for g in groups)
        shade = next(
            outcome
            for outcome in body["evidence"]["candidate_outcomes"]
            if outcome["proposed_target"] == "stone.color"
        )
        assert shade["qualification"]["lookup_performed"]
        assert shade["qualification"]["outcome"] == "no_published_terminology"
        assert not shade["qualification"]["claim_lookup_performed"]
        assert shade["qualification"]["claim_coverage"] == "not_looked_up"
        assert shade["outcome"] == "UNRESOLVED"
        assert body["delivered_reply"]["origin"] == "model"
        assert body["current_revision"]["design"][
            "center_stone"
        ] == parent.design.center_stone.model_dump(mode="json") | {
            k: None for k in set(groups[0]["stones"]) - set(parent.design.center_stone.model_dump())
        }
        retained = body
    with client_for(engine, PromptEnrichmentRuntimeConfig(), None) as (client, app):
        # Historical new-contract reads bind their retained published release,
        # independent of a changed current pin. No fallback/reinterpretation.
        current = app.state.prompt_enrichment_service.first_turn_knowledge
        app.state.prompt_enrichment_service.first_turn_knowledge = FirstTurnKnowledge(
            current.api, "not-the-retained-release"
        )
        response = client.get(
            f"/v1/sessions/{sid}/prompt-enrichment/first-turn?turn_version=2.0.0",
            headers={"X-Organization-ID": str(oid)},
        )
        assert response.status_code == 200, response.text
        assert response.json() == retained
