"""Focused preprod regressions; injected transport/SQLite, never live model evidence."""

import json
from types import SimpleNamespace

import httpx
import pytest
from test_conversation_model import context_inputs as context_inputs
from test_conversation_openai import config
from test_conversation_qwen import answer
from test_natural_turn import Model, get, post, prepare, real_client
from test_professional_knowledge_http import real_config as real_config
from test_semantic_proposal import inputs

from jewelai_api.conversation_openai import OpenAIConversationAdapter, refine_metal_sources
from jewelai_api.conversation_qwen import ConversationProviderError
from jewelai_api.llm_admin import LeasedModel
from jewelai_api.semantic_proposal import arbitrate


def test_compound_source_refinement_requires_unique_direct_owned_evidence(context_inputs):
    text = "I want elegant white gold earrings with two sapphires"
    proposal, args = inputs(context_inputs, text)
    changes = tuple(
        c.model_copy(update={"source": None, "source_phrase": "white gold"})
        if c.target in {"metal.material", "metal.color"}
        else c
        for c in proposal.changes
    )
    proposal = proposal.model_copy(update={"changes": changes})
    before = proposal.model_dump_json()
    source_args = {k: args[k] for k in ("text", "parsed", "runtime", "locale")}
    refined = refine_metal_sources(proposal, **source_args)
    material = next(c for c in refined.changes if c.target == "metal.material")
    assert (material.source.start, material.source.end, material.source.text) == (21, 25, "gold")
    color = next(c for c in refined.changes if c.target == "metal.color")
    assert (color.source.start, color.source.end, color.source.text) == (
        text.index("white"),
        text.index("white") + 5,
        "white",
    )
    decisions = arbitrate(refined, **args)
    assert [d.outcome for d in decisions] == ["ACCEPT", "ACCEPT", "ACCEPT", "CLARIFY", "CLARIFY"]
    assert proposal.model_dump_json() == before
    assert (
        next(
            d
            for c, d in zip(proposal.changes, arbitrate(proposal, **args), strict=True)
            if c.target == "metal.material"
        ).outcome
        == "CLARIFY"
    )

    # Without independent material evidence or a DIRECT match, leave the quote unresolved.
    no_material = args["parsed"].model_copy(
        update={
            "candidates": tuple(
                c for c in args["parsed"].candidates if c.target != "metal.material"
            )
        }
    )
    assert refine_metal_sources(proposal, **{**source_args, "parsed": no_material}) == proposal
    runtime = args["runtime"].model_copy(
        update={
            "language_mappings": tuple(
                m for m in args["runtime"].language_mappings if m.concept_id != "gold"
            )
        }
    )
    assert refine_metal_sources(proposal, **{**source_args, "runtime": runtime}) == proposal

    for raw in (
        "I want white gold earrings with white gold prongs.",
        "I want silver earrings with white gold prongs.",
    ):
        candidate, case = inputs(context_inputs, raw)
        candidate = candidate.model_copy(
            update={
                "changes": tuple(
                    c.model_copy(update={"source": None, "source_phrase": "white gold"})
                    if c.target == "metal.material" and c.value == "gold"
                    else c
                    for c in candidate.changes
                )
            }
        )
        assert refine_metal_sources(candidate, **{k: case[k] for k in source_args}) == candidate

    # Original Unicode character offsets survive even a supplementary code point.
    unicode_text = "💎 " + text
    candidate, case = inputs(context_inputs, unicode_text)
    candidate = candidate.model_copy(
        update={
            "changes": tuple(
                c.model_copy(update={"source": None, "source_phrase": "white gold"})
                if c.target == "metal.material"
                else c
                for c in candidate.changes
            )
        }
    )
    result = refine_metal_sources(candidate, **{k: case[k] for k in source_args})
    span = next(c.source for c in result.changes if c.target == "metal.material")
    assert (span.start, span.end, unicode_text[span.start : span.end]) == (23, 27, "gold")


def test_ru_en_compound_meaning_validated_rewrite_and_immutable_reload(
    engine, real_config, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-private")
    receipts = []
    for locale, question, failed_rewrite in (
        ("en", False, False),
        ("ru", False, False),
        ("en", True, False),
        ("ru", True, False),
        ("en", False, True),
    ):
        ru = locale == "ru"
        text = (
            (
                "Подойдут ли серьги из белого золота с двумя сапфирами?"
                if question
                else "Хочу элегантные серьги из белого золота с двумя сапфирами"
            )
            if ru
            else (
                "Would white gold earrings with two sapphires work?"
                if question
                else "I want elegant white gold earrings with two sapphires"
            )
        )
        good = (
            (
                "Вы упомянули серьги из белого золота с двумя сапфирами. "
                if question
                else "Сохранены серьги из белого золота. "
            )
            + "Два упомянутых сапфира на пару или на каждую серьгу?"
            if ru
            else (
                "You mentioned earrings made from white gold with two sapphires. "
                if question
                else "Your white gold earrings are saved. "
            )
            + "Are the two mentioned sapphires for the pair or for each earring?"
        )
        calls = []
        fake = Model(meaning="information" if question else "selection")

        class Adapter(OpenAIConversationAdapter):
            def _request(self, system, context, **kwargs):
                self.context = context
                return super()._request(system, context, **kwargs)

        holder = SimpleNamespace()

        def respond(
            request,
            calls=calls,
            fake=fake,
            ru=ru,
            good=good,
            question=question,
            failed_rewrite=failed_rewrite,
            holder=holder,
        ):
            wire = json.loads(request.content)
            calls.append(wire)
            data = json.loads(wire["messages"][1]["content"])
            if len(calls) == 1:
                assert "arbitration" not in data and "parsed" not in data
                meaning = fake.interpret(holder.adapter.context).model_dump(mode="json")
                changes = []
                for change in meaning["changes"]:
                    change["source_phrase"] = change.pop("source")["text"]
                    change.pop("proposal_id")
                    if not ru and change["target"] == "metal.material":
                        change["source_phrase"] = "white gold"
                    changes.append(change)
                body = {"intent": meaning["intent"], "changes": changes}
            elif len(calls) == 2:
                # HTTP/model identity succeed, but the fact guard must reject this.
                body = {
                    "text": good
                    if ru and not question
                    else "Все сведения сохранены."
                    if ru
                    else "Everything was saved."
                }
            else:
                assert len(calls) == 3  # Exactly one rewrite, not a transport retry loop.
                assert "validation" in wire["messages"][0]["content"].lower()
                assert "Everything was saved" not in wire["messages"][0]["content"]
                body = {"text": "Two sapphires per earring." if failed_rewrite else good}
            return httpx.Response(200, json=answer(body, model=holder.adapter.config.model))

        adapter = Adapter(
            config("gpt-4o-mini-2024-07-18"),
            client=httpx.Client(transport=httpx.MockTransport(respond)),
        )
        holder.adapter = adapter
        store = SimpleNamespace(
            valid=lambda *_: True, read=lambda: {"fence": 1}, environment="test"
        )
        leased = LeasedModel(adapter, store, "test-lease", "test-registry")
        with real_client(engine, real_config, conversation_model=leased) as (client, app, _):
            sid, oid, parent, request = prepare(client, app, locale, text)
            result = post(client, sid, oid, request)
            assert result.status_code == 201, result.json()
            body = result.json()
            state = body["current_revision"]["design"]
            if question:
                assert body["current_revision"] == parent.model_dump(mode="json")
            else:
                assert state["jewelry_type"]["value"] == "earrings"
                assert state["metal"]["material"]["value"] == "gold"
                assert state["metal"]["color"]["value"] == "white"
            assert state["center_stone"]["material"] is None and state["side_stones"] == []
            delivered = body["delivered_reply"]
            if failed_rewrite:
                assert delivered["origin"] == "fallback"
                assert delivered["failure_code"] == "invalid_reply"
                assert delivered["provider"] is None and delivered["model"] is None
                assert "Fallback reply" in delivered["text"]
            else:
                assert delivered["origin"] == "model" and delivered["failure_code"] is None
                assert delivered["text"] == good
                assert delivered["provider"] == "openai"
                assert delivered["model"] == adapter.config.model
            expected_calls = 2 if ru and not question else 3
            assert len(calls) == expected_calls
            assert get(client, sid, oid).json() == body
            assert post(client, sid, oid, request).json() == body
            assert len(calls) == expected_calls
            store.valid = lambda *_: False
            with pytest.raises(ConversationProviderError) as fenced:
                leased.rewrite_reply(adapter.context, feedback="Name only saved facts.")
            assert fenced.value.code == "runtime_fenced" and len(calls) == expected_calls
            receipts.append((sid, oid, request, body))
    with real_client(engine, real_config, conversation_model=None) as (client, _, _):
        for sid, oid, request, body in receipts:
            assert get(client, sid, oid).json() == body
            assert post(client, sid, oid, request).json() == body
