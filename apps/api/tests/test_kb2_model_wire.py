"""Provider-neutral typed wire with mocked transports; no provider acceptance."""

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from test_kb2_source_guards import parent
from test_kb2_source_guards import runtime as runtime

from jewelai_api.conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig
from jewelai_api.conversation_qwen import QwenConversationAdapter, QwenConversationConfig
from jewelai_api.natural_turn import REPLY_VERSION, NaturalTurnRequest, _context
from jewelai_api.semantic_kb2 import SemanticProposalV2


@pytest.mark.parametrize("provider", ["qwen", "openai"])
def test_typed_group_wire_keeps_all_source_properties_and_kb2_identity(
    runtime, engine, provider, monkeypatch
):
    before = parent()
    raw = "I want 18K gold earrings with oval sapphires."
    context = _context(
        SimpleNamespace(locale="en", role_id="customer"),
        uuid4(),
        NaturalTurnRequest(
            schema_version="2.0.0",
            turn_id=uuid4(),
            expected_revision_id=before.revision_id,
            original_text=raw,
        ),
        before,
        runtime,
    )
    changes = [
        dict(
            target="metal.purity",
            value={"value": 18.0, "unit": "karat"},
            component="product_body",
            disposition="selection",
            source_phrase="18K",
        ),
        dict(
            target="stone.shape",
            value="oval",
            component="stone",
            disposition="selection",
            source_phrase="oval",
            group_sources=["oval", "sapphires"],
        ),
    ]
    changes += [
        dict(
            target="metal.material",
            value="gold",
            component="product_body",
            disposition="selection",
            source_phrase="gold",
        ),
        dict(
            target="stone.material",
            value="sapphire",
            component="stone",
            disposition="selection",
            source_phrase="sapphires",
            group_sources=["oval", "sapphires"],
        ),
        dict(
            target="jewelry_type",
            value="earrings",
            component="product",
            disposition="selection",
            source_phrase="earrings",
        ),
    ]
    seen = []
    if provider == "qwen":
        config = QwenConversationConfig(
            endpoint="http://127.0.0.1:8080/v1/chat/completions",
            model="qwen3-1.7b-q4_k_m",
            model_sha256="0" * 64,
            runtime_build="test-only",
        )
        adapter = QwenConversationAdapter
    else:
        monkeypatch.setenv("OPENAI_API_KEY", "synthetic-not-a-secret")
        config = OpenAIConversationConfig(profile_id="test_typed", model="gpt-4o-mini-2024-07-18")
        adapter = OpenAIConversationAdapter

    def respond(request):
        body = json.loads(request.content)
        data = json.loads(body["messages"][1]["content"])
        assert data["input_contract"] == "jewelai.us01.first-turn/3.0.0"
        assert data["original_text"] == raw
        assert "stone.shape" in data["field_data"]["targets"]
        assert "metal.purity" in data["field_data"]["targets"]
        assert "knowledge_package_id" not in json.dumps(data)
        assert "source_parse" not in data
        if "candidate_outcomes" in data:
            assert data["knowledge_binding"] == runtime.binding.model_dump(mode="json")
            output = {
                "text": "Your gold earrings were saved."
                if data["state"]
                else "The details remain available for clarification."
            }
        else:
            output = {"intent": "creation", "changes": changes}
            if body["response_format"]["type"] == "json_schema":
                from jewelai_api.semantic_kb2 import SemanticChangeV2

                assert body["response_format"]["json_schema"]["strict"] is True
                encoded = []
                for index, change in enumerate(changes):
                    value = SemanticChangeV2(proposal_id=f"wire_{index}", **change).model_dump(
                        mode="json", exclude={"proposal_id", "source"}
                    )
                    value["value_json"] = json.dumps(value.pop("value"))
                    encoded.append(value)
                output = dict(output, changes=encoded)
            if provider == "qwen":
                schema = body["response_format"]["schema"]
                assert schema["properties"]["changes"]["maxItems"] == 64
        seen.append(data)
        return httpx.Response(
            200,
            json={
                "model": config.model,
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(output)}}],
            },
        )

    model = adapter(config, client=httpx.Client(transport=httpx.MockTransport(respond)))
    meaning = model.interpret(context)
    assert isinstance(meaning, SemanticProposalV2)
    assert meaning.changes[0].value == {"value": 18.0, "unit": "karat"}
    assert meaning.changes[1].group_sources == ("oval", "sapphires")
    assert model.draft_reply(context).prompt_version == REPLY_VERSION
    assert len(seen) == 2
    from kb2_http_support import client_for, get, post, prepare

    from jewelai_api.settings import PromptEnrichmentRuntimeConfig

    # Same real provider adapter, source/Parser/KB2/Matrix and durable API boundary.
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, app):
        sid, oid, _, command = prepare(client, app, "en", raw)
        response = post(client, sid, oid, command)
        assert response.status_code == 201, response.text
        receipt = response.json()
        assert receipt["evidence"]["meaning_origin"] == "model"
        assert receipt["delivered_reply"]["origin"] == "model"
        assert receipt["delivered_reply"]["text"] == "Your gold earrings were saved."
        assert receipt["evidence"]["knowledge_binding"] == runtime.binding.model_dump(mode="json")
        state = receipt["current_revision"]["design"]
        assert state["jewelry_type"]["value"] == "earrings"
        assert state["metal"]["material"]["value"] == "gold"
        assert state["metal"]["purity"]["value"] == {"value": 18.0, "unit": "karat"}
        assert len(state["stone_groups"]) == 1
        group = state["stone_groups"][0]
        assert group["stones"]["material"]["value"] == "sapphire"
        assert group["stones"]["shape"]["value"] == "oval"
        assert group["quantity"] is None and state["side_stones"] == []
        assert all(value is None for value in state["center_stone"].values())
        saved = [o for o in receipt["evidence"]["candidate_outcomes"] if o["outcome"] == "SAVED"]
        assert len(saved) == 5 and all(
            o["reason"] == "matrix_applied" and o["matrix"] for o in saved
        )
        persisted = app.state.prompt_enrichment_service.repository.get_current_revision(sid, oid)
        assert persisted.model_dump(mode="json") == receipt["current_revision"]
    with client_for(engine, PromptEnrichmentRuntimeConfig(), model) as (client, _):
        reloaded = get(client, sid, oid)
        assert reloaded.status_code == 200 and reloaded.json() == receipt
    assert len(seen) == 4  # Pure wire meaning/reply, API meaning/reply; GET does no inference.
    model.close()
