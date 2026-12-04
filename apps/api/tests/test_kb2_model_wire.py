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
    runtime, provider, monkeypatch
):
    before = parent()
    raw = "I want 18K gold with oval sapphires."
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
        config = OpenAIConversationConfig(profile_id="test_typed", model="gpt-4.1-mini-2025-04-14")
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
        if seen:
            assert data["knowledge_binding"] == runtime.binding.model_dump(mode="json")
            output = {"text": "The details remain available for clarification."}
        else:
            output = {"intent": "creation", "changes": changes}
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
    print(
        "KB2_MODEL_WIRE_EVIDENCE",
        json.dumps(
            dict(provider=provider, requests=seen, proposal=meaning.model_dump(mode="json")),
            ensure_ascii=False,
        ),
    )
