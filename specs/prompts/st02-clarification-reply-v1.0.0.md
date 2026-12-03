# ST-02 clarification interpretation and reply 1.0.0

Branch-scoped additive prompt; not an ST-01 prompt update. Runtime ownership is
`apps/api/src/jewelai_api/conversation_qwen.py` shared by the existing OpenAI adapter.

Gate: `turn_binding_json.contract == jewelai.st02.clarification-round/1.0.0`.
Reply provenance: `jewelai.st02.reply/1.0.0`. Immutable local commit identifies the
exact prompt bytes. The durable context hash binds actual committed revision, retained
source, candidate pin, governed field data, optional active question and server outcome.

Interpretation receives raw submitted answer (or retained original source during explicit
admission), locale, committed State and governed field targets/components/options. It
returns only the existing untrusted SemanticProposal wire shape with exact source_phrase.
No Parser candidates are sent as the model's answer. Model output has no write authority.

Reply receives the committed outcome. QUESTION asks only the active question. APPLIED
acknowledges the actual saved value using its governed localized term. CLARIFY asks which
value is meant without claiming a save. SKIPPED/UNKNOWN/NO_CHANGE allow continued typing
without repeating/replacing the question. No recommendations, extra facts, numeric claims,
review, confirmation or generation. Host validation and durable retention precede display;
a fallback is explicitly labelled. Model-generated wording quality remains unqualified
until separate real-provider and localized Studio acceptance.
