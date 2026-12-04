"""Offline provider-wire evidence only; no KB/State mutation or live acceptance."""

import ast
import copy
import json
import subprocess
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from jewelai_domain.models import DesignRevision, MessageSource
from jsonschema import Draft202012Validator

from jewelai_api.conversation_model import ConversationContext
from jewelai_api.conversation_openai import OpenAIConversationAdapter, OpenAIConversationConfig
from jewelai_api.conversation_qwen import ConversationProviderError, semantic_wire_schema
from jewelai_api.semantic_kb2 import SemanticChangeV2, SemanticProposalV2

CONTRACT = "jewelai.us01.first-turn/3.0.0"


def context():
    source = MessageSource(message_id="offline-source", recorded_at=datetime.now(UTC))
    revision = DesignRevision(
        schema_version="1.0.0",
        design_id=uuid4(),
        revision_id=uuid4(),
        revision=1,
        created_at=source.recorded_at,
        event=dict(action="create", source=source, reason="offline"),
        design={},
    )
    return ConversationContext(
        message_id=uuid4(),
        original_text="18K gold and oval sapphires",
        locale="en",
        role_id="RR-C25",
        committed_revision_json=revision.model_dump_json(),
        source_parse_json="null",
        knowledge_binding_json="{}",
        turn_binding_json=json.dumps({"contract_version": CONTRACT}),
        semantic_evidence_json=json.dumps({"contract_version": CONTRACT}),
    )


def wire_change(value):
    change = SemanticChangeV2(
        proposal_id="server-only",
        target="metal.purity",
        value=value,
        component="product_body",
        disposition="selection",
        source_phrase="18K",
        group_sources=("oval sapphires",),
    ).model_dump(mode="json", exclude={"proposal_id", "source"})
    change["value_json"] = json.dumps(change.pop("value"), ensure_ascii=False, allow_nan=False)
    return change


def adapter(raw, inspect=None, snapshot="gpt-4o-mini-2024-07-18"):
    def respond(request):
        payload = json.loads(request.content)
        if inspect:
            inspect(payload)
        return httpx.Response(
            200,
            json={
                "model": snapshot,
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(raw)}}],
            },
        )

    result = OpenAIConversationAdapter(
        OpenAIConversationConfig(profile_id="offline", model=snapshot),
        client=httpx.Client(transport=httpx.MockTransport(respond)),
    )
    result._headers = lambda: {}  # No environment/credential read, even with a local transport.
    return result


def test_openai_kb2_strict_wire_roundtrips_existing_json_values():
    values = [
        "earrings",
        {"value": 18, "unit": "karat"},
        {"length_mm": 6, "width_mm": 4, "depth_mm": 3},
        ["classic", "modern"],
        {"nested": {"a": [True, None, 1.25, "сапфир"]}},
        False,
        2,
        None,
    ]
    raw = {"intent": "creation", "changes": [wire_change(v) for v in values]}
    original = copy.deepcopy(raw)
    seen = []

    def inspect(payload):
        fmt = payload["response_format"]
        assert fmt["type"] == "json_schema"
        assert fmt["json_schema"]["strict"] is True
        schema = fmt["json_schema"]["schema"]
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(raw)

        def closed(node):
            if isinstance(node, dict):
                assert "default" not in node and "$ref" not in node
                if node.get("type") == "object":
                    assert node["additionalProperties"] is False
                    assert set(node["required"]) == set(node["properties"])
                for child in node.values():
                    closed(child)
            elif isinstance(node, list):
                for child in node:
                    closed(child)

        closed(schema)
        assert payload["model"] == "gpt-4o-mini" and payload["stream"] is False
        assert payload["store"] is False and payload["max_completion_tokens"] == 1024
        assert "value_json" in payload["messages"][0]["content"]
        seen.append(payload)

    model = adapter(raw, inspect)
    ctx = context()
    try:
        meaning = model.interpret(ctx)
    finally:
        model.close()
    assert isinstance(meaning, SemanticProposalV2) and len(seen) == 1
    assert [c.value for c in meaning.changes] == values
    assert [type(c.value) for c in meaning.changes] == [type(v) for v in values]
    assert all(c.group_sources == ("oval sapphires",) for c in meaning.changes)
    assert str(meaning.based_on_revision) == json.loads(ctx.committed_revision_json)["revision_id"]
    assert [c.proposal_id for c in meaning.changes] == [f"llm_{i}" for i in range(len(values))]
    assert raw == original


@pytest.mark.parametrize("bad", ["not_json", "duplicate_keys", "two_sources", "wrong_component"])
def test_openai_kb2_strict_wire_rejects_whole_invalid_envelope(bad):
    valid = wire_change("gold")
    invalid = wire_change({"value": 18, "unit": "karat"})
    if bad == "not_json":
        invalid["value_json"] = "NaN"
    elif bad == "duplicate_keys":
        invalid["value_json"] = '{"value":18,"value":14}'
    elif bad == "two_sources":
        invalid["selection_index"] = 0
    else:
        invalid["component"] = "metal"
    model = adapter({"intent": "creation", "changes": [valid, invalid]})
    try:
        with pytest.raises(ConversationProviderError) as caught:
            model.interpret(context())
        assert caught.value.code == "invalid_semantics"
    finally:
        model.close()


def test_openai_structured_meaning_does_not_change_other_payloads():
    model = adapter({})
    try:
        for phase, data in [
            ("reply", {"input_contract": CONTRACT}),
            ("meaning", {"input_contract": "jewelai.us01.first-turn/2.0.0"}),
            ("meaning", {"input_contract": CONTRACT, "clarification_round": {}}),
        ]:
            payload = model._payload(
                "existing prompt", data, phase=phase, schema=semantic_wire_schema()
            )
            assert payload["response_format"] == {"type": "json_object"}
            assert "value_json" not in payload["messages"][0]["content"]
    finally:
        model.close()


@pytest.mark.parametrize("snapshot", ["gpt-4.1-2025-04-14", "gpt-4.1-mini-2025-04-14"])
def test_other_openai_profiles_keep_exact_deployed_payload_and_decoder(snapshot):
    source = subprocess.check_output(
        ["git", "show", "4bc27fc1:apps/api/src/jewelai_api/conversation_openai.py"], text=True
    )
    original = next(
        n
        for c in ast.parse(source).body
        if isinstance(c, ast.ClassDef) and c.name == "OpenAIConversationAdapter"
        for n in c.body
        if isinstance(n, ast.FunctionDef) and n.name == "_payload"
    )
    namespace = {"json": json}
    exec(
        compile(ast.Module(body=[original], type_ignores=[]), "deployed_payload", "exec"), namespace
    )
    change = wire_change("gold")
    change["value"] = json.loads(change.pop("value_json"))
    model = adapter({"intent": "creation", "changes": [change]}, snapshot=snapshot)
    try:
        schema = semantic_wire_schema(typed=True)
        for phase, data in [
            ("meaning", {"input_contract": CONTRACT}),
            ("reply", {"input_contract": CONTRACT}),
            ("meaning", {"input_contract": CONTRACT, "clarification_round": {}}),
        ]:
            before = namespace["_payload"](model, "unchanged", data, phase=phase, schema=schema)
            after = model._payload("unchanged", data, phase=phase, schema=schema)
            assert json.dumps(after).encode() == json.dumps(before).encode()
        meaning = model.interpret(context())
        assert meaning.changes[0].value == "gold"
    finally:
        model.close()
